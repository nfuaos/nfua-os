"""Command line of Key Binder (no Qt loaded here)."""
import json
import os
import sys

from . import APP, NAME, VERSION, combo, gate

USAGE = """usage: %(app)s [--list [--json] [--all] [--layer L] [--key K]] [--plan "COMBO=ACTION"]
       %(app)s [--status] [--version] [--help]
       %(app)s [--layer L] [--key K] [--group N]   open the window (layer / key / layout shown)

  --list            every key binding with its source (active ones; --all adds inactive defaults)
  --json            the same as JSON (every binding, sources, counts, conflicts)
  --layer L         only that modifier layer: none, ctrl, alt, shift+ctrl, super ...
  --key K           only bindings on that physical key (XKB name: AC02, CAPS, FK01 ...)
  --plan C=A        dry run of a change: C = Alt+K, Ctrl+Alt+Delete, <Super>e ...; A = program:CMD,
                    shell:ID, wm:ACTION, key:KEYSYM (remap), none, default. Nothing is changed.
  --plan-restore-all  dry run of "Restore all" (the Xfce shortcut lists back to their defaults)

  writes (the user's; refused in an automation session; each one is one journal entry):
  --undo [ID]         undo the last change (or change ID) of the journal
  --changes [--json]  the journal: every change, what it did, its backup
  --changed-keys      shortcut properties changed through Key Binder (net of undos), one per line
  --export FILE       write a profile of the own shortcut lists + remaps (read only)
  --import FILE       make the shortcut lists + remaps equal to a profile (backup first)
  --backups           list the automatic backups
  --restore-backup F  put a backup (or profile) back
  --reset-remaps      remove every own key remap and load the plain keyboard map again
                      (from a text console: DISPLAY=:0 nfua-keybinder --reset-remaps)
  --apply-remaps [--after-login]  load the own remaps (the sign-in step; waits for the keyboard setup)
  --overlay         show the key overlay (cheat sheet); again = close it. Bind it to a key in the
                    window (shell action "Key Binder overlay"). Exit 3 = not shown over a
                    full-screen window or a game.
  --overlay-status  JSON of the shown overlay ({"visible": false} when none)
  --status          JSON: version, whether writes are allowed here, counts, theme (shown / chosen)
""" % {"app": APP}


def _filter(r, args):
    bs = r.bindings if "--all" in args or "--json" in args else [b for b in r.bindings if b.state != "inactive"]
    if "--layer" in args:
        i = args.index("--layer")
        layer = combo.layer_from_text(args[i + 1] if i + 1 < len(args) else "")
        bs = [b for b in bs if b.mods == layer]
    if "--key" in args:
        i = args.index("--key")
        k = args[i + 1].upper() if i + 1 < len(args) else ""
        bs = [b for b in bs if k in b.keys]
    return bs


def list_text(r, bs, out):
    out.write("%s %s: %d bindings (%d active), %d conflicts\n" % (
        NAME, VERSION, len(r.bindings), len(r.active()), len(r.conflicts)))
    if r.spec:
        out.write("keyboard: %s, layouts %s, options %s (%s)\n" % (
            r.spec.model, r.spec.layout, ",".join(r.spec.option_list) or "-", r.spec.origin))
    w = max([len(b.combo) for b in bs] + [10])
    for b in sorted(bs, key=lambda b: (b.source["id"], b.layer, b.combo)):
        flag = {"active": " ", "inactive": "-", "missing": "!", "planned": "~"}.get(b.state, "?")
        out.write("%s %-*s  %-8s %-40s  [%s]%s\n" % (
            flag, w, b.combo, b.kind, b.label[:40], b.source["label"], " *changed" if b.changed else ""))
    for c in r.conflicts:
        out.write("conflict on %s (%s): %s%s\n" % (c["combo"], c["key"], " / ".join(c["labels"]),
                                                  " (planned)" if c.get("planned") else ""))


WRITE_WORDS = ("--undo", "--import", "--restore-backup", "--reset-remaps", "--apply-remaps")


def _arg_after(args, word):
    i = args.index(word)
    return args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else None


def write_command(word, args):
    """The command-line writes. Same gate, backup and journal as the window; no countdown here
    (these are the ways back), so each prints exactly what it did."""
    from . import apply, store
    try:
        if word == "--undo":
            n = _arg_after(args, word)
            e = apply.undo(int(n) if n else None)
            sys.stdout.write("undone: %s (journal entry %d)\n" % (e["what"][6:], e["id"]))
        elif word in ("--import", "--restore-backup"):
            f = _arg_after(args, word)
            if not f:
                sys.stderr.write("%s: %s needs a file\n" % (APP, word))
                return 2
            prof = apply.read_profile(f)
            ops = apply.ops_for_profile(prof)
            if not ops:
                sys.stdout.write("nothing to change: the settings already equal %s\n" % f)
                return 0
            e = apply.run(ops, "%s %s" % ("import" if word == "--import" else "restore backup", os.path.basename(f)),
                          safety="red")
            sys.stdout.write("done: %d change(s) (journal entry %d; backup first: %s)\n" % (len(ops), e["id"], e["backup"]))
        elif word == "--reset-remaps":
            if not store.read_remaps() and not os.path.exists(store.autostart_path()):
                if os.environ.get("DISPLAY"):
                    from . import gate, xkbapply
                    ok, why = gate.writes_allowed(needs_display=True)
                    if not ok:
                        raise PermissionError(why)
                    xkbapply.apply(remaps={})
                sys.stdout.write("no own remaps%s\n" % (": the plain keyboard map was loaded again" if os.environ.get("DISPLAY") else ""))
                return 0
            e = apply.reset_remaps()
            sys.stdout.write("the own key remaps are gone (journal entry %d)%s\n" % (
                e["id"], "" if os.environ.get("DISPLAY") else "; no X display here: sign in again for a clean keyboard"))
        elif word == "--apply-remaps":
            return apply_remaps("--after-login" in args)
    except PermissionError as e:
        sys.stderr.write("%s: refused: %s\n" % (APP, e))
        return 1
    except (ValueError, OSError, store.WriteError) as e:
        sys.stderr.write("%s: %s\n" % (APP, e))
        return 1
    return 0


def apply_remaps(after_login):
    """The sign-in step: wait until the login's keyboard setup has run (it loads the layouts and
    options with setxkbmap, which would drop a remap loaded before it), then load the remaps on
    top of exactly those names, check them, and once more after a short while."""
    import time
    from . import gate, store, xkbapply
    rem = store.read_remaps()
    if not rem:
        return 0
    ok, why = gate.writes_allowed(needs_display=True)
    if not ok:
        sys.stderr.write("%s: refused: %s\n" % (APP, why))
        return 1
    disp = os.environ.get("DISPLAY")
    if after_login:
        end = time.monotonic() + 30
        time.sleep(2)
        while time.monotonic() < end and _setup_running(disp):
            time.sleep(0.5)
    try:
        xkbapply.apply(disp, rem)
        if after_login:
            time.sleep(3)
            if xkbapply.remaps_live(disp, rem):
                xkbapply.apply(disp, rem)
        missing = xkbapply.remaps_live(disp, rem)
    except store.WriteError as e:
        sys.stderr.write("%s: %s\n" % (APP, e))
        return 1
    if missing:
        sys.stderr.write("%s: remaps not in effect: %s\n" % (APP, missing))
        return 1
    sys.stdout.write("%d remap(s) loaded\n" % len(rem))
    return 0


def _setup_running(display):
    """Is a keyboard setup step of this session still running (a process of this user on the
    same display whose command line names a keyboard setup)?"""
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            if os.stat("/proc/" + pid).st_uid != os.getuid():
                continue
            cmd = open("/proc/%s/cmdline" % pid, "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
            if "keyboard-setup" not in cmd:
                continue
            env = open("/proc/%s/environ" % pid, "rb").read().split(b"\0")
        except OSError:
            continue
        d = next((e[8:].decode() for e in env if e.startswith(b"DISPLAY=")), "")
        if d.split(".")[0] == (display or "").split(".")[0]:
            return True
    return False


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if "--help" in args or "-h" in args:
        sys.stdout.write(USAGE)
        return 0
    if "--version" in args:
        print("%s %s" % (APP, VERSION))
        return 0
    if "--list" in args or "--json" in args:
        from . import readers
        try:
            r = readers.collect()
            bs = _filter(r, args)
        except ValueError as e:
            sys.stderr.write("%s: %s\n" % (APP, e))
            return 2
        if "--json" in args:
            d = r.as_dict()
            if "--layer" in args or "--key" in args:
                d["bindings"] = [b.as_dict() for b in bs]
            json.dump(d, sys.stdout, ensure_ascii=False, indent=1)
            sys.stdout.write("\n")
        else:
            list_text(r, bs, sys.stdout)
        return 0
    if "--status" in args:
        from . import look
        ok, why = gate.writes_allowed()
        from . import readers
        r = readers.collect()
        json.dump({"app": APP, "name": NAME, "version": VERSION, "writes_allowed": ok, "why": why,
                   "bindings": len(r.bindings), "active": len(r.active()), "conflicts": len(r.conflicts),
                   **look.status_fields()}, sys.stdout, indent=1)
        sys.stdout.write("\n")
        return 0
    if "--overlay" in args:
        from . import overlay
        from nfua_common import instance
        if instance.ask(overlay.socket_path(), "TOGGLE"):
            return 0                                   # the shown overlay closes: a toggle
        why = overlay.guard_reason()
        if why:
            sys.stderr.write("%s: no overlay: %s\n" % (APP, why))
            return 3
        from . import overlay_app
        return overlay_app.main(args)
    if "--overlay-status" in args:
        from . import overlay
        from nfua_common import instance
        r = instance.ask(overlay.socket_path(), "STATUS")
        sys.stdout.write((r or '{"visible": false}') + "\n")
        return 0
    for word in WRITE_WORDS:
        if word in args:
            return write_command(word, args)
    if "--changes" in args:
        from . import journal
        es = journal.entries()
        if "--json" in args:
            json.dump(es, sys.stdout, ensure_ascii=False, indent=1)
            sys.stdout.write("\n")
        else:
            gone = journal.undone_ids(es)
            for e in es:
                mark = ("undone" if e["id"] in gone
                        else ("undo of %s" % e["undo_of"] if e.get("undo_of")
                              else ("partial undo of %s" % e["partial_undo_of"] if e.get("partial_undo_of") else "")))
                sys.stdout.write("%4d  %s  %-50s %d op(s)  %s\n" % (e["id"], e.get("time", ""), e.get("what", "")[:50],
                                                                   len(e.get("ops", [])), mark))
            if not es:
                sys.stdout.write("no changes yet\n")
        return 0
    if "--changed-keys" in args:
        from . import journal
        for p in journal.changed_keys():
            sys.stdout.write(p + "\n")
        return 0
    if "--backups" in args:
        from . import store
        d = store.folder("backups")
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            sys.stdout.write(os.path.join(d, n) + "\n")
        return 0
    if "--export" in args:
        from . import apply
        i = args.index("--export")
        if i + 1 >= len(args):
            sys.stderr.write("%s: --export needs a file\n" % APP)
            return 2
        try:
            d = apply.snapshot("profile")
        except Exception as e:
            sys.stderr.write("%s: %s\n" % (APP, e))
            return 1
        with open(args[i + 1], "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1, sort_keys=True)
        sys.stdout.write("%s: %d shortcut properties, %d remaps\n" % (args[i + 1], len(d["xfconf"]), len(d["xkb"]["remaps"])))
        return 0
    if "--plan-restore-all" in args:
        from . import plan, readers
        json.dump(plan.restore_all(readers.collect()), sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n(dry run: nothing changed)\n")
        return 0
    if "--plan" in args:
        i = args.index("--plan")
        spec = args[i + 1] if i + 1 < len(args) else ""
        if "=" not in spec:
            sys.stderr.write("%s: --plan needs \"COMBO=ACTION\"\n" % APP)
            return 2
        from . import plan, readers
        try:
            d = plan.make(spec, readers.collect())
        except ValueError as e:
            sys.stderr.write("%s: %s\n" % (APP, e))
            return 2
        json.dump(d, sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n(dry run: nothing changed)\n")
        return 0
    known = {"--layer", "--key", "--group", "--json", "--after-login"}
    unknown = [a for a in args if a.startswith("-") and a not in known]
    if unknown:
        sys.stderr.write("%s: unknown option %s\n%s" % (APP, unknown[0], USAGE))
        return 2
    from . import app
    return app.main(args)
